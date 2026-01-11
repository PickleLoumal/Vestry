"""
Pipeline Service (v3.0 - SDUI).

Orchestrator-Driven Multi-Agent Analysis Pipeline with SDUI Support.

Flow: User Query -> Orchestrator (Plan) -> Scout + Quant (Parallel) -> Guardian -> Strategist -> Presenter

Key Design Changes (v3.0 - SDUI):
- Health-based routing: Routes to Presenters based on DataHealthStatus
- No exceptions for data issues: EMPTY/PARTIAL/UNAVAILABLE are valid states
- Presenter layer: Deterministic UI generation from semantic intent

Key Design Changes (v2.1):
- Dependency Injection: All agents injected via constructor
- Protocol-based: Depends on interfaces, not concrete implementations
- Testable: Easy to mock agents for unit testing
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncGenerator

from langfuse import observe

from vestry.agents.quant.models import QuantReport, QuantResultWithHealth
from vestry.domain.health import DataHealthReport, DataHealthStatus
from vestry.domain.interfaces import (
    IGuardianAgent,
    IOrchestrator,
    IQuantAgent,
    IScoutAgent,
    IStrategistAgent,
)
from vestry.logging import get_logger
from vestry.orchestrator.models import ExecutionPlan, QuantDirectives
from vestry.presentation.presenters.router import PresenterRouter
from vestry.presentation.schemas.widgets import WidgetResponse

logger = get_logger(__name__)


class PipelineService:
    """
    Analysis Pipeline Service with Dependency Injection.

    This service orchestrates the multi-agent analysis flow.
    All agent dependencies are injected via constructor, enabling:
    1. Unit testing with mocks
    2. Flexible agent substitution
    3. Clear dependency graph

    SDUI v3.0:
    - New run_sdui() method returns WidgetResponse with deterministic UI
    - Health-based routing for graceful degradation
    - Presenter layer for UI generation

    Architecture Note:
    - This is an Application layer service
    - It depends only on Domain interfaces (not concrete agents)
    - Concrete implementations are wired in Presentation layer
    """

    def __init__(
        self,
        orchestrator: IOrchestrator,
        scout_agent: IScoutAgent,
        quant_agent: IQuantAgent,
        guardian_agent: IGuardianAgent,
        strategist_agent: IStrategistAgent,
        presenter_router: PresenterRouter | None = None,
    ) -> None:
        """
        Initialize the Pipeline with injected dependencies.

        Args:
            orchestrator: Plans execution based on user query.
            scout_agent: Gathers external intelligence.
            quant_agent: Analyzes internal ledger data.
            guardian_agent: Validates data integrity.
            strategist_agent: Synthesizes final response.
            presenter_router: Optional presenter router for SDUI mode.
        """
        self._orchestrator = orchestrator
        self._scout = scout_agent
        self._quant = quant_agent
        self._guardian = guardian_agent
        self._strategist = strategist_agent
        self._presenter_router = presenter_router or PresenterRouter()

    def _extract_financial_profile(self, quant_report: QuantReport) -> dict[str, Any] | None:
        """
        Extract financial profile from quant report for routing decisions.
        
        This method extracts the dynamically-determined financial profile
        from the quant report, which is based on multi-dimensional analysis
        of the user's actual financial data (not hardcoded labels).
        
        Args:
            quant_report: QuantReport with financial metrics
        
        Returns:
            Financial profile dictionary if available, None otherwise
        """
        if not quant_report or not quant_report.metrics:
            return None
        
        # Handle both QuantReport (metrics is QuantMetrics) and AffordabilityReport (metrics is dict)
        metrics = quant_report.metrics
        if isinstance(metrics, dict):
            # AffordabilityReport case - metrics is a dict, try to get net_worth from it
            net_worth_data = metrics.get("net_worth")
            if not net_worth_data:
                return None
            # net_worth_data is also a dict in this case
            financial_structure = net_worth_data.get("financial_structure") if isinstance(net_worth_data, dict) else None
            if not financial_structure:
                return None
            # Convert dict to object-like access for downstream code
            class DictWrapper:
                def __init__(self, d):
                    for k, v in d.items():
                        setattr(self, k, v)
            financial_structure = DictWrapper(financial_structure)
            if hasattr(financial_structure, 'financial_profile') and financial_structure.financial_profile:
                financial_structure.financial_profile = DictWrapper(financial_structure.financial_profile)
        else:
            # QuantReport case - metrics is QuantMetrics Pydantic model
            net_worth = metrics.net_worth
            if not net_worth or not net_worth.financial_structure:
                return None
            financial_structure = net_worth.financial_structure
        
        # Check if financial_profile exists (from analytics layer)
        # This profile is dynamically determined based on actual financial indicators
        if hasattr(financial_structure, 'financial_profile') and financial_structure.financial_profile:
            profile = financial_structure.financial_profile
            return {
                "profile_type": profile.profile_type if hasattr(profile, 'profile_type') else profile.get("profile_type", "balanced_financials"),
                "confidence": profile.confidence if hasattr(profile, 'confidence') else profile.get("confidence", 0.5),
                "key_characteristics": profile.key_characteristics if hasattr(profile, 'key_characteristics') else profile.get("key_characteristics", []),
                "optimization_focus": profile.optimization_focus if hasattr(profile, 'optimization_focus') else profile.get("optimization_focus", []),
                "special_routing": profile.special_routing if hasattr(profile, 'special_routing') else profile.get("special_routing", False),
                "routing_reason": profile.routing_reason if hasattr(profile, 'routing_reason') else profile.get("routing_reason", "standard_analysis"),
                # Include raw financial indicators for strategist context
                "financial_indicators": {
                    "operational_net_worth": financial_structure.operational_net_worth,
                    "liquidity_coverage_months": financial_structure.liquidity_coverage_months,
                    "debt_quality_score": financial_structure.debt_quality_score,
                    "liquid_assets": financial_structure.liquid_assets,
                    "diagnosis_tags": financial_structure.diagnosis_tags,
                },
            }
        
        # Fallback: construct profile from raw financial structure
        # This handles cases where the profile wasn't pre-computed
        return {
            "profile_type": "balanced_financials",
            "confidence": 0.5,
            "key_characteristics": [],
            "optimization_focus": [],
            "special_routing": False,
            "routing_reason": "profile_not_computed",
            "financial_indicators": {
                "operational_net_worth": financial_structure.operational_net_worth,
                "liquidity_coverage_months": financial_structure.liquidity_coverage_months,
                "debt_quality_score": financial_structure.debt_quality_score,
                "liquid_assets": financial_structure.liquid_assets,
                "diagnosis_tags": financial_structure.diagnosis_tags,
            },
        }

    def _should_use_special_routing(self, financial_profile: dict[str, Any] | None, query: str, display_intent: str) -> bool:
        """
        Determine if special routing should be applied based on financial profile.
        
        This replaces the hardcoded HENRY routing with a dynamic system
        that respects the profile's own routing recommendations.
        
        IMPORTANT: Never override show_simulation_result - it already includes
        tactical options and risk assessment in SimulationPresenter.
        
        Args:
            financial_profile: Extracted financial profile dictionary
            query: User query
            display_intent: Current display intent from strategist
        
        Returns:
            True if special routing should be applied
        """
        if not financial_profile:
            return False
        
        # NEVER override simulation results - SimulationPresenter handles both
        # tactical options and risk assessment (TradeoffWidget)
        if display_intent == "show_simulation_result":
            return False
        
        # Primary check: respect the profile's own routing recommendation
        if financial_profile.get("special_routing", False):
            return True
        
        query_lower = query.lower()
        
        # Secondary check: query explicitly requests financial health analysis
        financial_health_keywords = [
            "net worth", "净资产", "财务状况", "financial health",
            "financial structure", "资产结构", "how am i doing",
            "financial profile", "资产分析",
        ]
        
        matches_keywords = any(kw in query_lower for kw in financial_health_keywords)
        
        # Tertiary check: current intent is too simple for profile complexity
        simple_intents = ["show_single_metric", "show_expense_breakdown", "show_income_breakdown"]
        is_simple_intent = display_intent in simple_intents
        
        # High-confidence profiles with simple intents should be upgraded
        confidence = financial_profile.get("confidence", 0)
        if confidence > 0.7 and is_simple_intent:
            return True
        
        return matches_keywords

    @observe(name="pipeline_run")
    async def run(
        self,
        portfolio: list[str] | None = None,
        query: str = "Portfolio and macro watch",
    ) -> dict[str, Any]:
        """
        Execute the full Vestry analysis pipeline.

        v2.1 Architecture:
        1. Orchestrator plans execution based on user query
        2. Scout and Quant execute in parallel based on directives
        3. Guardian validates Quant output
        4. Strategist synthesizes final response

        Error Handling:
        - Orchestrator failure: Falls back to Deep Scan mode
        - Agent failure: Continues with available data
        - Complete failure: Returns error response
        """
        start_time = time.perf_counter()
        logger.info("pipeline_start", query=query, portfolio=portfolio)

        try:
            # =====================================================
            # Phase 1: Planning (The Brain)
            # =====================================================
            plan = await self._plan_execution(query)

            # Log reasoning for observability
            logger.info(
                "pipeline_plan_generated",
                reasoning=plan.reasoning,
                scout_search=plan.scout_config.should_search,
                quant_mode=plan.quant_config.analysis_mode,
            )

            # =====================================================
            # Phase 2: Parallel Execution (Fan-out)
            # =====================================================
            scout_task = asyncio.create_task(
                self._scout.execute(plan.scout_config),
                name="scout_execute",
            )
            quant_task = asyncio.create_task(
                self._quant.execute(plan.quant_config),
                name="quant_execute",
            )

            # Wait for both with error handling
            execution_start = time.perf_counter()
            results = await asyncio.gather(
                scout_task,
                quant_task,
                return_exceptions=True,
            )
            execution_duration = time.perf_counter() - execution_start

            # =====================================================
            # Phase 3: Result Unpacking & Error Handling
            # =====================================================
            scout_result, quant_result = results

            # Handle Scout result
            scout_payload: dict[str, Any] = {}
            if isinstance(scout_result, Exception):
                logger.error("agent_failed", agent="scout", error=str(scout_result))
            else:
                scout_payload = scout_result.model_dump()
                logger.info(
                    "agent_success",
                    agent="scout",
                    summary_len=len(scout_payload.get("summary", "")),
                )

            # Handle Quant result
            quant_dict: dict[str, object] = {}
            quant_report_obj: QuantReport | None = None

            if isinstance(quant_result, Exception):
                logger.error("agent_failed", agent="quant", error=str(quant_result))
                quant_dict = {
                    "error": str(quant_result),
                    "focus": "Error",
                    "metrics": {},
                    "issues": [],
                }
            else:
                quant_report_obj = quant_result
                quant_dict = quant_result.model_dump()
                logger.info(
                    "agent_success", agent="quant", focus=quant_dict.get("focus")
                )

            # =====================================================
            # Phase 4: Guardian Validation
            # =====================================================
            issues: list[str] = []
            if (
                isinstance(quant_report_obj, QuantReport)
                and quant_report_obj.metrics.top_expenses
            ):
                expense_rows = quant_report_obj.metrics.top_expenses
                issues = self._guardian.verify_expense_summary(expense_rows)

            quant_dict = self._guardian.guard(quant_dict)
            all_issues = issues + quant_dict.get("issues", [])

            if all_issues:
                logger.warning(
                    "guardian_issues_detected", count=len(all_issues), issues=all_issues
                )

            # =====================================================
            # Phase 5: Strategist Synthesis
            # =====================================================
            final_result = await self._strategist.synthesize(
                scout=scout_payload,
                quant=quant_dict,
                issues=all_issues,
                user_query=query,
            )

            total_duration = time.perf_counter() - start_time
            logger.info(
                "pipeline_complete",
                duration_s=round(total_duration, 2),
                execution_duration_s=round(execution_duration, 2),
                status=final_result.get("status"),
            )

            return final_result

        except Exception as e:
            logger.exception("pipeline_critical_failure", error=str(e))
            return {
                "status": "error",
                "error": str(e),
                "recommendation": "Pipeline encountered a critical error. Please try again.",
                "query": query,
            }

        # NOTE: Do NOT call _cleanup() here!
        # Agents are singletons (via @lru_cache) and should persist across requests.
        # Closing their HTTP clients would break subsequent requests.
        # Cleanup should only happen on application shutdown.

    @observe(name="pipeline_run_sdui")
    async def run_sdui(
        self,
        query: str = "Portfolio and macro watch",
    ) -> WidgetResponse:
        """
        Execute the SDUI pipeline with health-based routing.

        SDUI v3.0 Architecture:
        1. Orchestrator plans execution based on user query
        2. Quant executes with health reporting (no exceptions for data issues)
        3. Health-based routing:
           - UNAVAILABLE -> Error Presenter
           - EMPTY -> Onboarding Presenter
           - PARTIAL/HEALTHY -> Strategist -> Intent Router -> Presenter
        4. Presenter generates deterministic WidgetResponse

        Returns:
            WidgetResponse: Structured UI response with widgets and layout
        """
        start_time = time.perf_counter()
        logger.info("pipeline_sdui_start", query=query, code_version="v3.1_scout_first")

        try:
            # =====================================================
            # Phase 1: Planning (The Brain)
            # =====================================================
            plan = await self._plan_execution(query)
            logger.info(
                "pipeline_sdui_plan_generated",
                reasoning=plan.reasoning,
                quant_mode=plan.quant_config.analysis_mode,
            )

            # =====================================================
            # Phase 2 & 3: Scout Search + Quant Preparation (Shared Logic)
            # =====================================================
            scout_payload, quant_directives, price_info = await self._execute_scout_and_prepare_quant(plan)
            
            # Use the new execute_with_health method that never throws
            quant_result: QuantResultWithHealth = await self._quant.execute_with_health(
                quant_directives
            )
            health = quant_result.health
            quant_report = quant_result.report

            logger.info(
                "pipeline_sdui_quant_complete",
                health_status=health.status.value,
                has_data=health.is_usable(),
            )

            # =====================================================
            # Phase 4: Health-Based Routing
            # =====================================================
            if health.is_critical():
                # Data unavailable - render error
                logger.info("pipeline_sdui_route_error")
                return self._presenter_router.render_system_error(health)

            if health.needs_onboarding():
                # New user - render onboarding
                logger.info("pipeline_sdui_route_onboarding")
                return self._presenter_router.render_onboarding(health)

            # =====================================================
            # Phase 4.5: Financial Profile Extraction (Dynamic)
            # =====================================================
            
            # Extract dynamic financial profile for routing decisions
            financial_profile = self._extract_financial_profile(quant_report)
            if financial_profile and financial_profile.get("special_routing"):
                logger.info(
                    "pipeline_financial_profile_extracted",
                    profile_type=financial_profile.get("profile_type", "unknown"),
                    confidence=financial_profile.get("confidence", 0),
                    routing_reason=financial_profile.get("routing_reason", "unknown"),
                )

            # =====================================================
            # Phase 5: Strategist Analysis (for usable data)
            # =====================================================

            # Guardian validation
            quant_dict = quant_report.model_dump()
            quant_dict = self._guardian.guard(quant_dict)
            
            # Inject financial profile context for strategist
            if financial_profile:
                quant_dict["financial_profile"] = financial_profile

            # Strategist synthesis (SDUI mode - returns StrategistOutputV2)
            strategist_result = await self._strategist.synthesize_sdui(
                scout=scout_payload,
                quant=quant_dict,
                issues=quant_dict.get("issues", []),
                user_query=query,
            )

            # Convert to dict for presenter routing
            strategist_output = strategist_result.model_dump()

            # Use display_intent from strategist output
            # Apply special routing if profile recommends it
            display_intent = strategist_result.display_intent
            original_intent = display_intent
            if self._should_use_special_routing(financial_profile, query, display_intent):
                display_intent = "show_tactical_advice"  # Upgrade to tactical advice for complex profiles
                strategist_output["profile_routing_applied"] = True
                logger.info(
                    "pipeline_special_routing_applied", 
                    original_intent=original_intent,
                    profile_type=financial_profile.get("profile_type") if financial_profile else None,
                )

            logger.info(
                "pipeline_sdui_strategist_complete",
                display_intent=display_intent,
            )

            # =====================================================
            # Phase 5: Presenter Routing
            # =====================================================
            response = self._presenter_router.route(
                display_intent=display_intent,
                quant_data=quant_report,
                strategist_output=strategist_output,  # Already a dict
                health=health,
            )

            total_duration = time.perf_counter() - start_time
            logger.info(
                "pipeline_sdui_complete",
                duration_s=round(total_duration, 2),
                display_intent=display_intent,
                widget_count=len(response.layout.sections),
            )

            return response

        except Exception as e:
            logger.exception("pipeline_sdui_critical_failure", error=str(e))
            # Return error widget instead of throwing
            health = DataHealthReport.unavailable(
                failed_sources=["pipeline"],
                error=str(e),
            )
            return self._presenter_router.render_system_error(health)

        # NOTE: Do NOT call _cleanup() here!
        # Agents are singletons (via @lru_cache) and should persist across requests.
        # Closing their HTTP clients would break subsequent requests.
        # Cleanup should only happen on application shutdown.

    # =========================================================================
    # Shared SDUI Helpers
    # =========================================================================
    
    async def _execute_scout_and_prepare_quant(
        self,
        plan: "ExecutionPlan",  # noqa: F821
    ) -> tuple[dict[str, Any], "QuantDirectives", dict[str, Any] | None]:  # noqa: F821
        """
        Execute Scout for price discovery and prepare QuantDirectives.
        
        This shared method ensures Scout → Price Extraction → Quant flow
        is consistent across run_sdui() and run_sdui_stream().
        
        Args:
            plan: Execution plan from orchestrator
            
        Returns:
            Tuple of:
            - scout_payload: Scout results (empty dict if no search)
            - quant_directives: Prepared QuantDirectives with correct analysis_mode
            - price_info: Price extraction info if price was discovered, None otherwise
        """
        scout_payload: dict[str, Any] = {}
        sim_params = plan.quant_config.simulation_params
        price_info: dict[str, Any] | None = None
        
        
        # Execute Scout FIRST for price discovery
        if plan.scout_config.should_search:
            try:
                scout_result = await self._scout.execute(plan.scout_config)
                scout_payload = scout_result.model_dump()
                
                # Price extraction strategy:
                # 1. If sim_params exists with product_name but no amount -> extract price
                # 2. If sim_params is None but Scout found price-related content -> try to extract
                product_name = sim_params.get("product_name") if sim_params else None
                needs_price_extraction = (
                    (sim_params and sim_params.get("amount", 0) == 0 and product_name) or
                    (not sim_params and self._should_extract_price_from_query(plan.intent_summary))
                )
                
                
                if needs_price_extraction:
                    # Strategy 1: Check if Scout already extracted the price (new v2 format)
                    extracted_price = scout_payload.get("extracted_price") or 0.0
                    if isinstance(extracted_price, (int, float)) and extracted_price > 0:
                        logger.info(
                            "pipeline_price_from_scout_direct",
                            price=extracted_price,
                            breakdown=scout_payload.get("price_breakdown"),
                        )
                        # CRITICAL FIX: Update sim_params with Scout's direct extraction
                        if sim_params:
                            sim_params = {
                                **sim_params,
                                "amount": extracted_price,
                            }
                        else:
                            sim_params = {
                                "amount": extracted_price,
                                "currency": "HKD",
                                "frequency": "one-off",
                                "product_name": product_name or plan.scout_config.search_topic or "expense",
                            }
                        price_info = {
                            "product": product_name or plan.scout_config.search_topic or "expense",
                            "price": extracted_price,
                            "breakdown": scout_payload.get("price_breakdown"),
                        }
                        logger.info(
                            "pipeline_price_extraction_applied",
                            strategy="scout_direct",
                            product=price_info["product"],
                            price=extracted_price,
                        )
                    else:
                        # Strategy 2: Fallback to LLM extraction from summary
                        if not product_name:
                            # Try search_topic first (more detailed), then intent_summary
                            product_name = self._extract_product_from_intent(plan.scout_config.search_topic)
                            if not product_name:
                                product_name = self._extract_product_from_intent(plan.intent_summary)
                        
                        # CRITICAL: Always prefer search_topic over product_name for LLM price extraction
                        product_desc = plan.scout_config.search_topic or product_name or "the item mentioned"
                        
                        if product_desc or scout_payload.get("summary"):
                            extracted_price = await self._extract_price_from_scout(
                                scout_payload, 
                                product_desc
                            )
                        
                        
                        if extracted_price > 0:
                            # Create or update sim_params
                            if sim_params:
                                sim_params = {
                                    **sim_params,
                                    "amount": extracted_price,
                                }
                            else:
                                sim_params = {
                                    "amount": extracted_price,
                                    "currency": "HKD",
                                    "frequency": "one-off",
                                    "product_name": product_name or "expense",
                                }
                            price_info = {
                                "product": product_name or "expense",
                                "price": extracted_price,
                            }
                            logger.info(
                                "pipeline_sdui_price_extracted",
                                product=product_name,
                                price=extracted_price,
                            )
            except Exception as e:
                logger.warning("pipeline_sdui_scout_failed", error=str(e))
        
        # Determine analysis mode: simulation when params exist with valid amount
        has_valid_simulation = sim_params and sim_params.get("amount", 0) > 0
        
        
        quant_directives = QuantDirectives(
            analysis_mode="simulation" if has_valid_simulation else "deep_scan",
            target_categories_intent=plan.quant_config.target_categories_intent,
            time_window_months=12,  # CRITICAL: Fixed to 12 to match sidebar default
            simulation_params=sim_params if has_valid_simulation else None,
        )
        
        logger.info(
            "pipeline_sdui_quant_directives",
            analysis_mode=quant_directives.analysis_mode,
            has_simulation_params=has_valid_simulation,
            simulation_amount=sim_params.get("amount") if sim_params else None,
        )
        
        return scout_payload, quant_directives, price_info

    async def run_sdui_stream(
        self,
        query: str = "Portfolio and macro watch",
    ) -> AsyncGenerator[str, None]:
        """
        Execute the SDUI pipeline with streaming events.
        
        Yields NDJSON events with structured progress information:
        - type: "event" for progress updates, "result" for final response
        - event: Event name (e.g., "pipeline_sdui_start")
        - agent: Agent name (e.g., "Quant", "Scout")
        - timestamp: ISO 8601 timestamp
        - duration_ms: Duration in milliseconds (if available)
        - message: Human-readable message
        - progress: Progress percentage (0.0 - 1.0)
        - metadata: Additional context
        
        Returns:
            AsyncGenerator[str, None]: NDJSON stream of events
        """
        start_time = time.perf_counter()
        
        def emit_event(
            event: str,
            agent: str,
            message: str,
            duration_ms: int | None = None,
            progress: float | None = None,
            metadata: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            """Helper to create structured event."""
            elapsed = time.perf_counter() - start_time
            if progress is None:
                # Estimate progress based on event name
                progress_map = {
                    "pipeline_sdui_start": 0.0,
                    "pipeline_sdui_plan_generated": 0.1,
                    "pipeline_sdui_quant_start": 0.2,
                    "pipeline_sdui_quant_complete": 0.5,
                    "pipeline_sdui_scout_start": 0.3,
                    "pipeline_sdui_scout_complete": 0.6,
                    "pipeline_sdui_strategist_start": 0.7,
                    "pipeline_sdui_strategist_complete": 0.9,
                    "pipeline_sdui_presenter_start": 0.95,
                    "pipeline_sdui_complete": 1.0,
                }
                progress = progress_map.get(event, elapsed / 10.0)  # Fallback: assume 10s total
            
            return {
                "type": "event",
                "event": event,
                "agent": agent,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.%fZ", time.gmtime()),
                "duration_ms": duration_ms,
                "elapsed_ms": int(elapsed * 1000),
                "message": message,
                "progress": min(1.0, max(0.0, progress)),
                "metadata": metadata or {},
            }
        
        try:
            # Phase 1: Planning
            emit_start = time.perf_counter()
            yield json.dumps(emit_event(
                "pipeline_sdui_start",
                "System",
                f"Starting analysis pipeline for: {query[:50]}...",
                progress=0.0,
                metadata={"query": query},
            )) + "\n"
            
            plan = await self._plan_execution(query)
            plan_duration = int((time.perf_counter() - emit_start) * 1000)
            
            yield json.dumps(emit_event(
                "pipeline_sdui_plan_generated",
                "Orchestrator",
                f"Execution plan generated: {plan.quant_config.analysis_mode} mode",
                duration_ms=plan_duration,
                progress=0.1,
                metadata={
                    "reasoning": plan.reasoning[:100],
                    "quant_mode": plan.quant_config.analysis_mode,
                    "scout_search": plan.scout_config.should_search,
                },
            )) + "\n"
            
            # Phase 2: Scout Search + Price Discovery (BEFORE Quant)
            # Uses shared logic via _execute_scout_and_prepare_quant
            scout_start = time.perf_counter()
            if plan.scout_config.should_search:
                yield json.dumps(emit_event(
                    "pipeline_sdui_scout_start",
                    "Scout",
                    "Gathering market intelligence & pricing...",
                    progress=0.2,
                )) + "\n"
            
            scout_payload, quant_directives, price_info = await self._execute_scout_and_prepare_quant(plan)
            
            if plan.scout_config.should_search:
                scout_duration = int((time.perf_counter() - scout_start) * 1000)
                price_msg = f" (Price found: HK${price_info['price']:,.0f})" if price_info else ""
                yield json.dumps(emit_event(
                    "pipeline_sdui_scout_complete",
                    "Scout",
                    f"Market data retrieved{price_msg}",
                    duration_ms=scout_duration,
                    progress=0.3,
                    metadata={
                        "market_data_count": len(scout_payload.get("market_data", {})),
                        "signals_count": len(scout_payload.get("signals", [])),
                        "price_extracted": price_info,
                    },
                )) + "\n"
            
            # Phase 3: Quant Execution with directives from shared logic
            quant_start = time.perf_counter()
            yield json.dumps(emit_event(
                "pipeline_sdui_quant_start",
                "Quant",
                f"Analyzing ledger data ({quant_directives.analysis_mode} mode)...",
                progress=0.4,
            )) + "\n"
            
            quant_result: QuantResultWithHealth = await self._quant.execute_with_health(
                quant_directives
            )
            quant_duration = int((time.perf_counter() - quant_start) * 1000)
            health = quant_result.health
            quant_report = quant_result.report
            
            yield json.dumps(emit_event(
                "pipeline_sdui_quant_complete",
                "Quant",
                f"Ledger analysis complete: {health.status.value}",
                duration_ms=quant_duration,
                progress=0.6,
                metadata={
                    "health_status": health.status.value,
                    "has_data": health.is_usable(),
                    "analysis_mode": quant_directives.analysis_mode,
                },
            )) + "\n"
            
            # Phase 4: Health-Based Routing
            if health.is_critical():
                yield json.dumps(emit_event(
                    "pipeline_sdui_route_error",
                    "System",
                    "Data unavailable - rendering error state",
                    progress=1.0,
                )) + "\n"
                result = self._presenter_router.render_system_error(health)
                yield json.dumps({"type": "result", "data": result.model_dump()}) + "\n"
                return
            
            if health.needs_onboarding():
                yield json.dumps(emit_event(
                    "pipeline_sdui_route_onboarding",
                    "System",
                    "New user detected - rendering onboarding",
                    progress=1.0,
                )) + "\n"
                result = self._presenter_router.render_onboarding(health)
                yield json.dumps({"type": "result", "data": result.model_dump()}) + "\n"
                return
            
            # Phase 5: Strategist
            strategist_start = time.perf_counter()
            yield json.dumps(emit_event(
                "pipeline_sdui_strategist_start",
                "Strategist",
                "Synthesizing analysis and recommendations...",
                progress=0.7,
            )) + "\n"
            
            quant_dict = quant_report.model_dump()
            quant_dict = self._guardian.guard(quant_dict)
            
            # Extract dynamic financial profile for routing
            financial_profile = self._extract_financial_profile(quant_report)
            if financial_profile:
                quant_dict["financial_profile"] = financial_profile
                if financial_profile.get("special_routing"):
                    yield json.dumps(emit_event(
                        "pipeline_financial_profile_detected",
                        "System",
                        f"Profile: {financial_profile.get('profile_type', 'unknown')} (confidence: {financial_profile.get('confidence', 0):.0%})",
                        progress=0.75,
                    )) + "\n"
            
            strategist_result = await self._strategist.synthesize_sdui(
                scout=scout_payload,
                quant=quant_dict,
                issues=quant_dict.get("issues", []),
                user_query=query,
            )
            
            # Convert to dict for presenter routing
            strategist_output = strategist_result.model_dump()
            
            strategist_duration = int((time.perf_counter() - strategist_start) * 1000)
            display_intent = strategist_result.display_intent
            
            # Apply special routing if profile recommends it
            if self._should_use_special_routing(financial_profile, query, display_intent):
                display_intent = "show_tactical_advice"  # Upgrade to tactical advice
                strategist_output["profile_routing_applied"] = True
                logger.info(
                    "pipeline_special_routing_applied",
                    original_intent=display_intent,
                    profile_type=financial_profile.get("profile_type") if financial_profile else None,
                )
            
            yield json.dumps(emit_event(
                "pipeline_sdui_strategist_complete",
                "Strategist",
                f"Analysis complete: {display_intent}",
                duration_ms=strategist_duration,
                progress=0.9,
                metadata={
                    "display_intent": display_intent,
                    "analysis_summary": strategist_result.analysis_summary[:100],
                },
            )) + "\n"
            
            # Phase 6: Presenter
            presenter_start = time.perf_counter()
            yield json.dumps(emit_event(
                "pipeline_sdui_presenter_start",
                "Presenter",
                f"Generating UI layout: {display_intent}",
                progress=0.95,
            )) + "\n"
            
            response = self._presenter_router.route(
                display_intent=display_intent,
                quant_data=quant_report,
                strategist_output=strategist_output,
                health=health,
            )
            
            presenter_duration = int((time.perf_counter() - presenter_start) * 1000)
            total_duration = time.perf_counter() - start_time
            
            yield json.dumps(emit_event(
                "pipeline_sdui_complete",
                "System",
                f"Pipeline complete in {total_duration:.2f}s",
                duration_ms=int(total_duration * 1000),
                progress=1.0,
                metadata={
                    "total_duration_s": round(total_duration, 2),
                    "widget_count": len(response.layout.sections),
                    "display_intent": display_intent,
                },
            )) + "\n"
            
            yield json.dumps({"type": "result", "data": response.model_dump()}) + "\n"
            
        except Exception as e:
            logger.exception("pipeline_sdui_critical_failure", error=str(e))
            yield json.dumps(emit_event(
                "pipeline_sdui_error",
                "System",
                f"Pipeline failed: {str(e)}",
                progress=1.0,
                metadata={"error": str(e), "error_type": type(e).__name__},
            )) + "\n"
            
            health = DataHealthReport.unavailable(
                failed_sources=["pipeline"],
                error=str(e),
            )
            result = self._presenter_router.render_system_error(health)
            yield json.dumps({"type": "result", "data": result.model_dump()}) + "\n"

    async def _plan_execution(self, query: str) -> ExecutionPlan:
        """
        Execute the planning phase with graceful degradation.

        Steps:
        1. Get account schema from Quant for context injection
        2. Call Orchestrator to generate plan
        3. On failure, return fallback plan
        """
        try:
            # Get account schema for context injection
            logger.info("pipeline_fetch_schema_start")
            account_schema = await self._quant.get_account_schema_summary()
            logger.info("pipeline_schema_fetched", count=len(account_schema))

            # Generate plan
            logger.info("pipeline_orchestrator_plan_start")
            plan = await self._orchestrator.plan(query, account_schema=account_schema)

            return plan

        except Exception as e:
            logger.error("pipeline_planning_failed", error=str(e))
            logger.info("pipeline_fallback_activated")
            return ExecutionPlan.fallback_default(f"Planning failed: {e}")

    def _should_extract_price_from_query(self, intent_summary: str) -> bool:
        """
        Check if the query intent suggests we should extract a price.
        
        Returns True for queries about affordability, purchases, travel, etc.
        """
        intent_lower = intent_summary.lower()
        affordability_keywords = [
            "afford", "buy", "purchase", "spend", "cost",
            "trip", "travel", "flight", "vacation", "holiday",
            "price", "how much", "expensive",
        ]
        return any(kw in intent_lower for kw in affordability_keywords)
    
    def _extract_product_from_intent(self, intent_summary: str) -> str | None:
        """
        Extract product/service name from intent summary or search_topic.
        
        Handles both simple patterns and complex search_topic strings.
        """
        import re
        
        if not intent_summary:
            return None
        
        # For complex search_topic strings (e.g., "luxury comfortable 1-month trip New York costs 2025 flights...")
        # Extract the core product/service description
        # Pattern: extract everything before "costs", "price", "budget", "expenses", or year
        complex_pattern = r'^(.+?)(?:\s+(?:costs?|price|budget|expenses?|202[0-9]|flights?|hotels?|accommodations?)).*$'
        match = re.search(complex_pattern, intent_summary, re.IGNORECASE)
        if match:
            extracted = match.group(1).strip()
            # Clean up: remove common filler words
            extracted = re.sub(r'\b(?:luxury|comfortable|1-month|one-month|from|to|in)\b', '', extracted, flags=re.IGNORECASE).strip()
            if extracted:
                return extracted
        
        # Common patterns for products/services in intent (original patterns)
        patterns = [
            r'(trip to \w+(?:\s+\w+)*)',
            r'(flight to \w+(?:\s+\w+)*)',
            r'(vacation (?:to|in) \w+(?:\s+\w+)*)',
            r'(buy (?:a |an )?[\w\s]+)',
            r'(purchase (?:a |an )?[\w\s]+)',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, intent_summary, re.IGNORECASE)
            if match:
                return match.group(1).strip()
        
        return None

    async def _extract_price_from_scout(
        self,
        scout_payload: dict[str, Any],
        product_name: str,
    ) -> float:
        """
        Extract product price from Scout search results using LLM (xAI Grok).
        
        Uses AI to intelligently parse and extract prices from unstructured text,
        handling various formats, currencies, and contextual information.
        
        Args:
            scout_payload: Scout search results
            product_name: Product name to search for
            
        Returns:
            Extracted price in HKD, or 0 if not found
        """
        from vestry.infrastructure.clients.llm import AsyncLLMClient
        
        # Combine all text from Scout results
        text_sources = []
        
        # Summary (most important - contains agentic search results)
        if summary := scout_payload.get("summary"):
            text_sources.append(f"Summary: {summary}")
        
        # Signals
        for signal in scout_payload.get("signals", []):
            if desc := signal.get("description"):
                text_sources.append(f"Signal: {desc}")
        
        # Structured citations (x.ai inline citations with content)
        for citation in scout_payload.get("structured_citations", []):
            if content := citation.get("content") or citation.get("text") or citation.get("snippet"):
                text_sources.append(f"Citation: {content[:500]}")
        
        # Search results content (legacy field, may not exist)
        for result in scout_payload.get("search_results", []):
            if content := result.get("content"):
                text_sources.append(f"Source: {content[:500]}")
        
        combined_text = "\n".join(text_sources)
        
        if not combined_text.strip():
            return 0.0
        
        # Use LLM (xAI Grok) to extract price
        product_query = product_name
        
        prompt = f"""You are a financial assistant extracting prices from search results.

Query: "{product_query}"

Search Results:
{combined_text[:4000]}

Task: Extract the TOTAL estimated cost in HKD for the query above.

Rules:
1. For travel/trips: SUM all components (flights + hotels + meals + activities + misc)
2. Currency conversion rates: 1 USD = 7.8 HKD, 1 EUR = 8.5 HKD, 1 GBP = 10 HKD, 1 CNY = 1.1 HKD
3. If a range is given (e.g., $3000-$5000), use the MIDPOINT
4. If "per day" costs are given, multiply by the trip duration (assume 7 days if not specified)
5. If "per person" costs are given, assume 1 person unless specified otherwise
6. Round to nearest whole number

Output ONLY a single number (the total in HKD). No text, no currency symbols, no commas.
If you cannot determine a price, output: 0

Total HKD:"""

        try:
            llm_client = AsyncLLMClient(timeout=30)
            price_str = await llm_client.chat(
                messages=[{"role": "user", "content": prompt}],
                max_tokens=50,
                temperature=0,
            )
            await llm_client.close()
            
            # Clean up any non-numeric characters except decimal point
            price_str = ''.join(c for c in price_str.strip() if c.isdigit() or c == '.')
            
            if price_str:
                price = float(price_str)
                # Sanity check: reasonable price range
                # Lower bound: HKD 1,000 (cheap local trip)
                # Upper bound: HKD 5,000,000 (luxury extended trip)
                if 1000 <= price <= 5000000:
                    logger.info(
                        "pipeline_price_extracted_llm",
                        product=product_name,
                        price=price,
                        source="xai_grok",
                    )
                    return price
                else:
                    logger.warning(
                        "pipeline_price_sanity_failed",
                        product=product_name,
                        price=price,
                        reason="outside_range_1000_5000000",
                    )
        except Exception as e:
            logger.warning("pipeline_price_extraction_failed", error=str(e))
        
        return 0.0

    async def _cleanup(self) -> None:
        """Clean up agent resources with error handling."""
        cleanup_tasks = [
            self._orchestrator.close(),
            self._scout.close(),
            self._strategist.close(),
        ]

        results = await asyncio.gather(*cleanup_tasks, return_exceptions=True)

        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.warning("cleanup_task_failed", task_index=i, error=str(result))


# =====================================================
# Legacy Function (Backward Compatibility Shim)
# =====================================================


async def run_pipeline(
    portfolio: list[str] | None = None,
    query: str = "Portfolio and macro watch",
) -> dict[str, Any]:
    """
    Legacy pipeline entry point for backward compatibility.

    DEPRECATED: Use PipelineService with dependency injection for new code.

    This function instantiates concrete agents directly (violating DIP)
    for backward compatibility with existing code.
    """
    # Import concrete implementations only in legacy shim
    from vestry.agents.guardian import GuardianAgent
    from vestry.agents.quant import QuantAgent
    from vestry.agents.scout import ScoutAgent
    from vestry.agents.strategist import StrategistAgent
    from vestry.orchestrator import Orchestrator

    # Create service with concrete implementations
    service = PipelineService(
        orchestrator=Orchestrator(),
        scout_agent=ScoutAgent(),
        quant_agent=QuantAgent(),
        guardian_agent=GuardianAgent(),
        strategist_agent=StrategistAgent(),
    )

    return await service.run(portfolio=portfolio, query=query)
