"""
Pipeline Service (v2.1 - DI-Enabled).

Orchestrator-Driven Multi-Agent Analysis Pipeline.

Flow: User Query -> Orchestrator (Plan) -> Scout + Quant (Parallel) -> Guardian -> Strategist

Key Design Changes (v2.1):
- Dependency Injection: All agents injected via constructor
- Protocol-based: Depends on interfaces, not concrete implementations
- Testable: Easy to mock agents for unit testing
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from langfuse import observe

from vestry.agents.quant.models import QuantReport
from vestry.domain.interfaces import (
    IGuardianAgent,
    IOrchestrator,
    IQuantAgent,
    IScoutAgent,
    IStrategistAgent,
)
from vestry.logging import get_logger
from vestry.orchestrator.models import ExecutionPlan

logger = get_logger(__name__)


class PipelineService:
    """
    Analysis Pipeline Service with Dependency Injection.

    This service orchestrates the multi-agent analysis flow.
    All agent dependencies are injected via constructor, enabling:
    1. Unit testing with mocks
    2. Flexible agent substitution
    3. Clear dependency graph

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
    ) -> None:
        """
        Initialize the Pipeline with injected dependencies.

        Args:
            orchestrator: Plans execution based on user query.
            scout_agent: Gathers external intelligence.
            quant_agent: Analyzes internal ledger data.
            guardian_agent: Validates data integrity.
            strategist_agent: Synthesizes final response.
        """
        self._orchestrator = orchestrator
        self._scout = scout_agent
        self._quant = quant_agent
        self._guardian = guardian_agent
        self._strategist = strategist_agent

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

        finally:
            # Ensure resources are cleaned up
            await self._cleanup()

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
