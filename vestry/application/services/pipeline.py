"""
Pipeline Service (v4.0 - Intent-Driven Architecture).

Orchestrator-Driven Multi-Agent Analysis Pipeline.

Flow: User Query -> Orchestrator (Plan with Intent) -> Agents (based on required_agents) -> Strategist -> Presenter

Architecture:
- Intent-driven routing: Uses taxonomy.required_agents to skip unnecessary agents
- Output schema from taxonomy: Drives Presenter selection directly
- No redundant LLM calls: Strategist only generates content, not UI decisions
- Health-based routing: Routes to Presenters based on DataHealthStatus
- Dependency Injection: All agents injected via constructor (DIP)
- Protocol-based: Depends on interfaces, not concrete implementations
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
from vestry.presentation.schemas.contracts import ResponseType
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

    v4.0 Intent-Driven Architecture:
    - deep_scan() returns WidgetResponse using intent-based routing
    - Uses plan.required_agents to conditionally execute agents
    - Uses plan.output_schema to route to correct Presenter
    - Health-based routing for graceful degradation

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

    @observe(name="pipeline_deep_scan")
    async def deep_scan(
        self,
        query: str = "Portfolio and macro watch",
    ) -> WidgetResponse:
        """
        Execute the analysis pipeline with intent-driven routing.

        v4.0 Intent-Driven Architecture:
        1. Orchestrator plans execution with Intent metadata
        2. Agents execute based on plan.required_agents (skip unnecessary agents)
        3. Health-based routing for error/onboarding states
        4. Strategist generates content using plan.output_schema
        5. Presenter routes based on output_schema from taxonomy

        Returns:
            WidgetResponse: Structured UI response with widgets and layout
        """
        start_time = time.perf_counter()
        logger.info("pipeline_deep_scan_start", query=query, code_version="v4.0_intent_driven")

        try:
            # =====================================================
            # Phase 1: Planning (The Brain)
            # =====================================================
            plan = await self._plan_execution(query)
            logger.info(
                "pipeline_plan_generated",
                intent_code=plan.intent_code,
                required_agents=plan.required_agents,
                output_schema=plan.output_schema,
                quant_mode=plan.quant_config.analysis_mode,
            )

            # =====================================================
            # Phase 2: Agent Execution (Based on required_agents)
            # =====================================================
            required_agents = plan.required_agents
            output_schema = ResponseType(plan.output_schema)

            # Scout execution (only if required)
            scout_payload: dict[str, Any] = {}
            price_info: dict[str, Any] | None = None
            
            if "scout" in required_agents and plan.scout_config.should_search:
                scout_payload, quant_directives, price_info = await self._execute_scout_and_prepare_quant(plan)
            else:
                # No scout needed - use original quant config
                quant_directives = plan.quant_config
                logger.info("pipeline_scout_skipped", reason="not_in_required_agents")

            # Quant execution (only if required)
            health: DataHealthReport
            quant_report: QuantReport | None = None
            
            if "quant" in required_agents:
                quant_result: QuantResultWithHealth = await self._quant.execute_with_health(
                    quant_directives
                )
                health = quant_result.health
                quant_report = quant_result.report
                
                logger.info(
                    "pipeline_quant_complete",
                    health_status=health.status.value,
                    has_data=health.is_usable(),
                )
            else:
                # No quant needed - create minimal health report
                health = DataHealthReport.healthy()
                logger.info("pipeline_quant_skipped", reason="not_in_required_agents")

            # =====================================================
            # Phase 3: Health-Based Routing
            # =====================================================
            if health.is_critical():
                logger.info("pipeline_route_error")
                return self._presenter_router.render_system_error(health)

            if health.needs_onboarding():
                logger.info("pipeline_route_onboarding")
                return self._presenter_router.render_onboarding(health)

            # =====================================================
            # Phase 4: Guardian Validation + Financial Profile
            # =====================================================
            quant_dict: dict[str, Any] = {}
            financial_profile: dict[str, Any] | None = None
            
            if quant_report:
                quant_dict = quant_report.model_dump()
                
                # Guardian validation (only if guardian in required_agents)
                if "guardian" in required_agents:
                    quant_dict = self._guardian.guard(quant_dict)
                
                # Extract financial profile for context
                financial_profile = self._extract_financial_profile(quant_report)
                if financial_profile:
                    quant_dict["financial_profile"] = financial_profile

            # =====================================================
            # Phase 5: Strategist Analysis
            # =====================================================
            strategist_output: dict[str, Any] = {}
            
            if "strategist" in required_agents:
                # Strategist synthesis with output_schema guidance
                strategist_result = await self._strategist.synthesize(
                    scout=scout_payload,
                    quant=quant_dict,
                    output_schema=output_schema,
                    issues=quant_dict.get("issues", []),
                    user_query=query,
                )
                strategist_output = strategist_result.model_dump()
                
                logger.info(
                    "pipeline_strategist_complete",
                    output_schema=output_schema.value,
                )
            else:
                logger.info("pipeline_strategist_skipped", reason="not_in_required_agents")

            # =====================================================
            # Phase 6: Presenter Routing (Based on output_schema)
            # =====================================================
            response = self._presenter_router.route_by_schema(
                output_schema=output_schema,
                quant_data=quant_report,
                strategist_output=strategist_output,
                health=health,
            )

            total_duration = time.perf_counter() - start_time
            logger.info(
                "pipeline_complete",
                duration_s=round(total_duration, 2),
                intent_code=plan.intent_code,
                output_schema=output_schema.value,
                widget_count=len(response.layout.sections),
            )

            return response

        except Exception as e:
            logger.exception("pipeline_critical_failure", error=str(e))
            health = DataHealthReport.unavailable(
                failed_sources=["pipeline"],
                error=str(e),
            )
            return self._presenter_router.render_system_error(health)

    # =========================================================================
    # Shared Pipeline Helpers
    # =========================================================================
    
    async def _execute_scout_and_prepare_quant(
        self,
        plan: "ExecutionPlan",  # noqa: F821
    ) -> tuple[dict[str, Any], "QuantDirectives", dict[str, Any] | None]:  # noqa: F821
        """
        Execute Scout for price discovery and prepare QuantDirectives.
        
        This shared method ensures Scout → Price Extraction → Quant flow
        is consistent across deep_scan() and deep_scan_stream().
        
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
                                "pipeline_price_extracted",
                                product=product_name,
                                price=extracted_price,
                            )
            except Exception as e:
                logger.warning("pipeline_scout_failed", error=str(e))
        
        # Determine analysis mode: simulation when params exist with valid amount
        has_valid_simulation = sim_params and sim_params.get("amount", 0) > 0
        
        
        quant_directives = QuantDirectives(
            analysis_mode="simulation" if has_valid_simulation else "deep_scan",
            target_categories_intent=plan.quant_config.target_categories_intent,
            time_window_months=12,  # CRITICAL: Fixed to 12 to match sidebar default
            simulation_params=sim_params if has_valid_simulation else None,
        )
        
        logger.info(
            "pipeline_quant_directives",
            analysis_mode=quant_directives.analysis_mode,
            has_simulation_params=has_valid_simulation,
            simulation_amount=sim_params.get("amount") if sim_params else None,
        )
        
        return scout_payload, quant_directives, price_info

    async def deep_scan_stream(
        self,
        query: str = "Portfolio and macro watch",
    ) -> AsyncGenerator[str, None]:
        """
        Execute the analysis pipeline with streaming events.
        
        Yields NDJSON events with structured progress information:
        - type: "event" for progress updates, "result" for final response
        - event: Event name (e.g., "pipeline_start")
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
                progress_map = {
                    "pipeline_start": 0.0,
                    "pipeline_plan_generated": 0.1,
                    "pipeline_quant_start": 0.2,
                    "pipeline_quant_complete": 0.5,
                    "pipeline_scout_start": 0.3,
                    "pipeline_scout_complete": 0.6,
                    "pipeline_strategist_start": 0.7,
                    "pipeline_strategist_complete": 0.9,
                    "pipeline_presenter_start": 0.95,
                    "pipeline_complete": 1.0,
                }
                progress = progress_map.get(event, elapsed / 10.0)
            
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
                "pipeline_start",
                "System",
                f"Starting analysis pipeline for: {query[:50]}...",
                progress=0.0,
                metadata={"query": query},
            )) + "\n"
            
            plan = await self._plan_execution(query)
            plan_duration = int((time.perf_counter() - emit_start) * 1000)
            required_agents = plan.required_agents
            output_schema = ResponseType(plan.output_schema)
            
            yield json.dumps(emit_event(
                "pipeline_plan_generated",
                "Orchestrator",
                f"Intent: {plan.intent_code}, Agents: {required_agents}",
                duration_ms=plan_duration,
                progress=0.1,
                metadata={
                    "intent_code": plan.intent_code,
                    "required_agents": required_agents,
                    "output_schema": output_schema.value,
                },
            )) + "\n"
            
            # Phase 2: Scout (if required)
            scout_payload: dict[str, Any] = {}
            price_info: dict[str, Any] | None = None
            
            if "scout" in required_agents and plan.scout_config.should_search:
                scout_start = time.perf_counter()
                yield json.dumps(emit_event(
                    "pipeline_scout_start",
                    "Scout",
                    "Gathering market intelligence...",
                    progress=0.2,
                )) + "\n"
                
                scout_payload, quant_directives, price_info = await self._execute_scout_and_prepare_quant(plan)
                
                scout_duration = int((time.perf_counter() - scout_start) * 1000)
                price_msg = f" (Price: HK${price_info['price']:,.0f})" if price_info else ""
                yield json.dumps(emit_event(
                    "pipeline_scout_complete",
                    "Scout",
                    f"Market data retrieved{price_msg}",
                    duration_ms=scout_duration,
                    progress=0.3,
                    metadata={"price_extracted": price_info},
                )) + "\n"
            else:
                quant_directives = plan.quant_config
                if "scout" not in required_agents:
                    yield json.dumps(emit_event(
                        "pipeline_scout_skipped",
                        "Scout",
                        "Scout not required for this intent",
                        progress=0.3,
                    )) + "\n"
            
            # Phase 3: Quant (if required)
            health: DataHealthReport
            quant_report: QuantReport | None = None
            
            if "quant" in required_agents:
                quant_start = time.perf_counter()
                yield json.dumps(emit_event(
                    "pipeline_quant_start",
                    "Quant",
                    f"Analyzing ledger ({quant_directives.analysis_mode})...",
                    progress=0.4,
                )) + "\n"
                
                quant_result: QuantResultWithHealth = await self._quant.execute_with_health(
                    quant_directives
                )
                quant_duration = int((time.perf_counter() - quant_start) * 1000)
                health = quant_result.health
                quant_report = quant_result.report
                
                yield json.dumps(emit_event(
                    "pipeline_quant_complete",
                    "Quant",
                    f"Analysis complete: {health.status.value}",
                    duration_ms=quant_duration,
                    progress=0.6,
                    metadata={"health_status": health.status.value},
                )) + "\n"
            else:
                health = DataHealthReport.healthy()
                yield json.dumps(emit_event(
                    "pipeline_quant_skipped",
                    "Quant",
                    "Quant not required for this intent",
                    progress=0.6,
                )) + "\n"
            
            # Phase 4: Health-Based Routing
            if health.is_critical():
                yield json.dumps(emit_event(
                    "pipeline_route_error",
                    "System",
                    "Data unavailable - rendering error state",
                    progress=1.0,
                )) + "\n"
                result = self._presenter_router.render_system_error(health)
                yield json.dumps({"type": "result", "data": result.model_dump()}) + "\n"
                return
            
            if health.needs_onboarding():
                yield json.dumps(emit_event(
                    "pipeline_route_onboarding",
                    "System",
                    "New user detected - rendering onboarding",
                    progress=1.0,
                )) + "\n"
                result = self._presenter_router.render_onboarding(health)
                yield json.dumps({"type": "result", "data": result.model_dump()}) + "\n"
                return
            
            # Phase 5: Guardian + Strategist
            quant_dict: dict[str, Any] = {}
            if quant_report:
                quant_dict = quant_report.model_dump()
                if "guardian" in required_agents:
                    quant_dict = self._guardian.guard(quant_dict)
                
                financial_profile = self._extract_financial_profile(quant_report)
                if financial_profile:
                    quant_dict["financial_profile"] = financial_profile
            
            strategist_output: dict[str, Any] = {}
            if "strategist" in required_agents:
                strategist_start = time.perf_counter()
                yield json.dumps(emit_event(
                    "pipeline_strategist_start",
                    "Strategist",
                    "Synthesizing recommendations...",
                    progress=0.7,
                )) + "\n"
                
                strategist_result = await self._strategist.synthesize(
                    scout=scout_payload,
                    quant=quant_dict,
                    output_schema=output_schema,
                    issues=quant_dict.get("issues", []),
                    user_query=query,
                )
                strategist_output = strategist_result.model_dump()
                strategist_duration = int((time.perf_counter() - strategist_start) * 1000)
                
                yield json.dumps(emit_event(
                    "pipeline_strategist_complete",
                    "Strategist",
                    f"Analysis complete",
                    duration_ms=strategist_duration,
                    progress=0.9,
                    metadata={"output_schema": output_schema.value},
                )) + "\n"
            else:
                yield json.dumps(emit_event(
                    "pipeline_strategist_skipped",
                    "Strategist",
                    "Strategist not required for this intent",
                    progress=0.9,
                )) + "\n"
            
            # Phase 6: Presenter
            presenter_start = time.perf_counter()
            yield json.dumps(emit_event(
                "pipeline_presenter_start",
                "Presenter",
                f"Generating UI: {output_schema.value}",
                progress=0.95,
            )) + "\n"
            
            response = self._presenter_router.route_by_schema(
                output_schema=output_schema,
                quant_data=quant_report,
                strategist_output=strategist_output,
                health=health,
            )
            
            total_duration = time.perf_counter() - start_time
            
            yield json.dumps(emit_event(
                "pipeline_complete",
                "System",
                f"Pipeline complete in {total_duration:.2f}s",
                duration_ms=int(total_duration * 1000),
                progress=1.0,
                metadata={
                    "total_duration_s": round(total_duration, 2),
                    "widget_count": len(response.layout.sections),
                    "output_schema": output_schema.value,
                },
            )) + "\n"
            
            yield json.dumps({"type": "result", "data": response.model_dump()}) + "\n"
            
        except Exception as e:
            logger.exception("pipeline_critical_failure", error=str(e))
            yield json.dumps(emit_event(
                "pipeline_error",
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


